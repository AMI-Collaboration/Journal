(define (problem power_safety_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    fridge - object
    microwave - object
    stoveBurner - object
    kitchen - object
  )
  (:init
    (at robot1 kitchen)
    ; Remove inaction from initial state so actions can be performed.
    ; (inaction robot1) 
    (switch-on robot1 fridge)
    (switch-on robot1 microwave)
    (switch-on robot1 stoveBurner)
  )
  (:goal
    (and
      (switch-off robot1 fridge)
      (switch-off robot1 microwave)
      (switch-off robot1 stoveBurner)
    )
  )
)