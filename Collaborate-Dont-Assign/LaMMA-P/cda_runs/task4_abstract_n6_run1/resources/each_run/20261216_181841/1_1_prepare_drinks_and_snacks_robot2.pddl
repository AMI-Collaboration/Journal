(define (problem prepare_drinks_and_snacks_robot2)
  (:domain robot2)
  (:objects
    robot2 - robot
    coffeeMachine - object
    wineBottle - object
    counterTop - object
    startinglocation - object
  )
  (:init
    (at robot2 startinglocation)
    (at-location coffeeMachine counterTop)
    ; Removed (inaction robot2) as it conflicts with preconditions requiring not(inaction ?robot)
  )
  (:goal
      (and 
        ; Updated goal conditions to match available predicates in domain
        (switch-on robot2 coffeeMachine)
        (cleaned robot2 wineBottle)
        ; Ensure that robot is not inaction after performing tasks
        (not(inaction robot2))
      )
  )
)