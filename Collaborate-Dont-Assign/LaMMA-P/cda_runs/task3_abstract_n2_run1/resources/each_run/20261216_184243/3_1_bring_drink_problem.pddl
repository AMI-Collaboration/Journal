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
    (inaction robot1)
  )
  (:goal
    (and
      (holding robot1 Cup)
    )
  )
)