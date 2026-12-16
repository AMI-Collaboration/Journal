(define (problem bring_drink_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    CoffeeMachine - object
    Cup - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location CoffeeMachine counterTop)
    (at-location Cup counterTop)
    ; Removed (inaction robot1) since it conflicts with action preconditions
  )
  (:goal
    (and
      (holding robot1 Cup)
    )
  )
)